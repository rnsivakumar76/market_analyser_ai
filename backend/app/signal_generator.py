from typing import List, Optional
from .models import (
    TrendAnalysis, PullbackAnalysis, StrengthAnalysis, 
    TradeSignal, Signal, CandleAnalysis, StrategySettings,
    FundamentalsAnalysis, RelativeStrengthAnalysis, SignalConflict,
    PullbackWarningAnalysis, BlowOffTopAnalysis, TradeVerdict, DecisionReading, TradePlan
)
from domain.signals.scoring_engine import compute_composite_score, classify_recommendation
from domain.signals.filter_engine import apply_all_hard_filters
from domain.signals.conflict_detector import detect_signal_conflict as _domain_detect_conflict
from domain.signals.breakout_guard import evaluate_breakout as _domain_evaluate_breakout
from domain.signals.verdict import (compute_verdict as _domain_compute_verdict,
    directions_conflict, evidence_impact, reference_direction,
    resolve_final_decision as _domain_resolve_final_decision)
from domain.constants import ANALYSIS_TIMEFRAMES
from domain.constants import (
    SIGNAL_CONVICTION_THRESHOLD,
    SIGNAL_TACTICAL_THRESHOLD,
    FILTER_ADX_THRESHOLD,
    SIGNAL_ADX_TRENDING,
    SIGNAL_ADX_STRONG,
)


def _effective_conviction_threshold(base_threshold: int, adx_value: Optional[float]) -> int:
    """Adaptive conviction threshold by trend regime.

    Strong/trending markets allow slightly faster activation; weak markets demand
    extra confirmation.
    """
    if adx_value is None:
        return base_threshold
    if adx_value >= SIGNAL_ADX_STRONG:
        return max(55, base_threshold - 10)
    if adx_value >= SIGNAL_ADX_TRENDING:
        return max(60, base_threshold - 5)
    if adx_value < 20:
        return min(80, base_threshold + 5)
    return base_threshold


def _normalize_aggressiveness_mode(mode: Optional[str]) -> str:
    normalized = (mode or "balanced").strip().lower()
    if normalized not in {"conservative", "balanced", "aggressive"}:
        return "balanced"
    return normalized


def _apply_aggressiveness_to_threshold(mode: str, threshold: int) -> int:
    if mode == "conservative":
        return min(94, threshold + 10)
    if mode == "aggressive":
        return max(45, threshold - 10)
    return threshold


def effective_conviction_threshold(base_threshold: int, adx_value: Optional[float], aggressiveness_mode: Optional[str]) -> int:
    threshold = _effective_conviction_threshold(base_threshold, adx_value)
    return _apply_aggressiveness_to_threshold(_normalize_aggressiveness_mode(aggressiveness_mode), threshold)


def _normalize_strategy_mode(mode: Optional[str]) -> str:
    normalized = (mode or "long_term").strip().lower()
    if normalized not in {"long_term", "short_term", "intraday"}:
        return "long_term"
    return normalized


def _derive_execution_profile(
    recommendation: Signal,
    trade_worthy: bool,
    score: int,
    reasons: List[str],
    adx_value: Optional[float],
    aggressiveness_mode: str,
) -> tuple[str, str, str]:
    blocked = any(
        marker in reason
        for reason in reasons
        for marker in ("Filter:", "Beta Filter", "Trigger Filter", "Alpha Filter")
    )
    score_abs = abs(score)
    macro_caution = any("Macro Caution" in reason for reason in reasons)

    # Check if this qualifies as a tactical setup (strong bias but not full conviction)
    is_tactical = not trade_worthy and recommendation != Signal.NEUTRAL and score_abs >= SIGNAL_TACTICAL_THRESHOLD

    if aggressiveness_mode == "aggressive":
        conditional_min_score = 12
    elif aggressiveness_mode == "conservative":
        conditional_min_score = 28
    else:
        conditional_min_score = 15  # Balanced: more active (was 20)

    if trade_worthy and not blocked:
        execution_state = "ready"
    elif is_tactical or (recommendation != Signal.NEUTRAL and score_abs >= conditional_min_score):
        execution_state = "conditional"
    else:
        execution_state = "stand_aside"

    if aggressiveness_mode == "aggressive":
        ready_a_cutoff = 74
        conditional_b_cutoff = 38
    elif aggressiveness_mode == "conservative":
        ready_a_cutoff = 95
        conditional_b_cutoff = 62
    else:
        ready_a_cutoff = 80  # Balanced: more active (was 85)
        conditional_b_cutoff = 45  # Balanced: more active (was 50)

    if execution_state == "ready" and score_abs >= ready_a_cutoff:
        opportunity_grade = "A"
    elif execution_state == "ready":
        opportunity_grade = "B"
    elif execution_state == "conditional" and score_abs >= conditional_b_cutoff:
        opportunity_grade = "B"
    elif execution_state == "conditional":
        opportunity_grade = "C"
    else:
        opportunity_grade = "D"

    if execution_state == "stand_aside":
        suggested_size_text = "0.0x (no entry)"
    elif execution_state == "conditional":
        if is_tactical:
            # Tactical setups get reduced size
            if aggressiveness_mode == "aggressive":
                suggested_size_text = "0.5x (tactical reduced size)"
            elif aggressiveness_mode == "conservative":
                suggested_size_text = "0.25x (tactical reduced size)"
            else:
                suggested_size_text = "0.35x (tactical reduced size)"
        elif aggressiveness_mode == "aggressive":
            suggested_size_text = "0.65x (aggressive starter on trigger close)"
        elif aggressiveness_mode == "conservative":
            suggested_size_text = "0.35x (conservative starter on trigger close)"
        else:
            suggested_size_text = "0.5x (starter size on trigger close)"
    else:
        if adx_value is not None and adx_value >= SIGNAL_ADX_STRONG and score_abs >= ready_a_cutoff:
            suggested_size_text = "1.0x (full size)"
        else:
            if aggressiveness_mode == "aggressive":
                suggested_size_text = "0.95x (high-conviction risk-on setup)"
            elif aggressiveness_mode == "conservative":
                suggested_size_text = "0.55x (capital-preservation full setup)"
            else:
                suggested_size_text = "0.75x (controlled full-risk setup)"

    if macro_caution and execution_state != "stand_aside":
        suggested_size_text = "0.5x (macro caution cap)"

    if execution_state != 'ready':
        suggested_size_text = '0.0x (no entry; await confirmation)'
    return execution_state, opportunity_grade, suggested_size_text


def generate_trade_signal(
    trend: TrendAnalysis,
    pullback: PullbackAnalysis,
    strength: StrengthAnalysis,
    candle: CandleAnalysis,
    benchmark_direction: Signal = Signal.NEUTRAL,
    settings: StrategySettings = None,
    current_price: float = None,
    tech_indicators = None,
    volatility = None,
    fundamentals: FundamentalsAnalysis = None,
    relative_strength: RelativeStrengthAnalysis = None,
    blowoff_top: BlowOffTopAnalysis = None,
    strategy_mode: str = "long_term",
    pullback_warning: PullbackWarningAnalysis = None,
    news_sentiment_label: Optional[str] = None,
    benchmark_symbol: str = "benchmark",
    **kwargs
) -> TradeSignal:
    """
    Generate a composite trade signal based on all analyses.
    
    Ideal setup (bullish):
    1. Monthly trend is bullish (uptrend)
    2. Weekly has pulled back to support
    3. Daily showing strength/momentum in trend direction
    
    Score: -100 (strong sell) to +100 (strong buy)
    """
    # ── Domain layer: composite score ────────────────────────────────────────
    threshold = settings.conviction_threshold if settings else SIGNAL_CONVICTION_THRESHOLD
    adx_threshold = settings.adx_threshold if settings else FILTER_ADX_THRESHOLD
    aggressiveness_mode = _normalize_aggressiveness_mode(
        settings.aggressiveness_mode if settings else "balanced"
    )
    strategy_mode = _normalize_strategy_mode(strategy_mode)
    enforce_blowoff_guardrail = strategy_mode == "long_term"

    components = compute_composite_score(
        trend_direction=trend.direction.value,
        pullback_detected=pullback.detected,
        near_support=pullback.near_support,
        strength_direction=strength.signal.value,
        adx=float(strength.adx) if strength.adx is not None else None,
    )
    score = components.composite
    reasons = list(components.reasons)

    adx_value = strength.adx

    # Contextual score refinements happen BEFORE final recommendation/classification.
    # Breakout trap guard: only reward breakouts that are trend-aligned AND volume-confirmed.
    # Counter-trend or thin-volume breakouts get NO boost and are flagged as trap risk.
    breakout_trap = False
    breakout_reason = ""
    if tech_indicators and tech_indicators.trend_breakout in ("bullish_breakout", "bearish_breakout"):
        guard = _domain_evaluate_breakout(
            breakout_type=tech_indicators.trend_breakout,
            breakout_confidence=float(tech_indicators.breakout_confidence or 0.0),
            trend_direction=trend.direction.value,
            strength_direction=strength.signal.value,
        )
        score = max(min(score + guard.score_delta, 100), -100)
        breakout_trap = guard.is_trap
        breakout_reason = guard.reason
        if guard.reason:
            reasons.append(guard.reason)

    if pullback_warning and pullback_warning.is_warning:
        if trend.direction == Signal.BULLISH:
            score = max(score - 20, 0)
        elif trend.direction == Signal.BEARISH:
            score = min(score + 20, 0)
        reasons.append(f"Caution: {pullback_warning.description}")

    label = (news_sentiment_label or "").strip().lower()
    if label == "bullish":
        score = min(score + 10, 100)
        reasons.append("Positive News Sentiment (+10 boost)")
    elif label == "bearish":
        score = max(score - 10, -100)
        reasons.append("Negative News Sentiment (-10 penalty)")

    if relative_strength:
        if relative_strength.label == "Leader":
            score = min(score + 15, 100)
            reasons.append(f"Market Leader: Strong Relative Strength vs {benchmark_symbol} (+15 boost)")
        elif relative_strength.label == "Laggard":
            score = max(score - 15, -100)
            reasons.append(f"Market Laggard: Weak Relative Strength vs {benchmark_symbol} (-15 penalty)")

    if blowoff_top and blowoff_top.applicable:
        if blowoff_top.signals.structure_break:
            if enforce_blowoff_guardrail:
                score = max(score - 10, -100)
            reasons.append("Oil Blow-Off breakdown confirmed (+bearish follow-through edge)")
        elif blowoff_top.detected and blowoff_top.entry_state == "armed" and score < 0:
            if enforce_blowoff_guardrail:
                score = min(score + 12, 0)
                reasons.append("Oil Blow-Off detected without structure break — avoid premature short, wait for breakdown trigger")
            else:
                reasons.append("Blow-Off Watch: setup armed; track breakdown trigger for potential larger downside wave")

    effective_threshold = effective_conviction_threshold(threshold, adx_value, aggressiveness_mode)
    if effective_threshold != threshold:
        reasons.append(
            f"Adaptive conviction threshold active: {effective_threshold} (base {threshold}, mode={aggressiveness_mode}, ADX={adx_value:.1f})"
        )

    recommendation_str, trade_worthy = classify_recommendation(score, effective_threshold)
    recommendation = Signal(recommendation_str)

    if (
        blowoff_top
        and blowoff_top.applicable
        and blowoff_top.detected
        and recommendation == Signal.BEARISH
        and not blowoff_top.signals.structure_break
        and blowoff_top.entry_state in {"armed", "wait"}
        and enforce_blowoff_guardrail
    ):
        if trade_worthy:
            trade_worthy = False
        reasons.append("Blow-Off Guardrail: bearish bias allowed, but execution stays conditional until structure break confirms")

    if not trade_worthy:
        if score >= 20:
            reasons.append("Bullish setup developing - wait for trigger close confirmation")
        elif score <= -20:
            reasons.append("Bearish setup developing - wait for trigger close confirmation")
        else:
            reasons.append("No clear setup - keep capital protected until direction confirms")

    # ADX pass-through reason — tier the wording to match the regime engine so
    # "high" is never claimed while the regime label still reads NORMAL/ranging.
    if adx_value is not None:
        if adx_value >= SIGNAL_ADX_STRONG:
            reasons.append(f"Trend strength very strong (ADX={adx_value:.1f})")
        elif adx_value >= SIGNAL_ADX_TRENDING:
            reasons.append(f"Trend strength strong — trending (ADX={adx_value:.1f})")
        elif adx_value > adx_threshold:
            reasons.append(f"Trend strength adequate but still developing (ADX={adx_value:.1f})")

    # ── Domain layer: all hard filters ───────────────────────────────────────
    is_outperforming = relative_strength.is_outperforming if relative_strength else None
    has_high_impact = fundamentals.has_high_impact_events if fundamentals else False

    trade_worthy, score, blocked_reasons = apply_all_hard_filters(
        recommendation=recommendation.value,
        trade_worthy=trade_worthy,
        composite_score=score,
        adx=adx_value if adx_value is not None else 0.0,
        benchmark_direction=benchmark_direction.value,
        candle_is_bullish=candle.is_bullish,
        candle_pattern=candle.pattern,
        has_high_impact_events=has_high_impact,
        is_outperforming=is_outperforming,
        adx_threshold=adx_threshold,
    )
    reasons.extend(blocked_reasons)
    recommendation_str, score_qualified = classify_recommendation(score, effective_threshold)
    recommendation = Signal(recommendation_str)
    trade_worthy = trade_worthy and score_qualified
    entry_blockers = [reason for reason in blocked_reasons if 'Filter' in reason]
    if not score_qualified:
        entry_blockers.append(f'Conviction {abs(score)} is below the current {effective_threshold} threshold')
    if directions_conflict(trend.direction.value, strength.signal.value):
        trade_worthy = False
        entry_blockers.append('Primary trend and execution momentum disagree; wait for alignment')

    # ADX hard-filter blocked case: when adx_value is low and it DID block, add a fallback reason
    if not trade_worthy and adx_value is not None and adx_value <= adx_threshold:
        if not any("ADX" in r for r in reasons):
            reasons.append(f"Filter: Trend strength (ADX={adx_value:.1f}) too low. Threshold: {adx_threshold}")

    # Candle confirmation reason (when candle was fine, add it)
    if candle.is_bullish is not None and not any("Trigger Filter" in r for r in reasons):
        if (recommendation == Signal.BULLISH and candle.is_bullish is True) or \
           (recommendation == Signal.BEARISH and candle.is_bullish is False):
            reasons.append(f"Price Action Trigger confirmed: {candle.description}")

    execution_state, opportunity_grade, suggested_size_text = _derive_execution_profile(
        recommendation=recommendation,
        trade_worthy=trade_worthy,
        score=score,
        reasons=reasons,
        adx_value=adx_value,
        aggressiveness_mode=aggressiveness_mode,
    )

    action_plan = "Stand Aside"
    action_plan_details = "Market conditions do not support a high-probability trade."
    psychological_guard = "Discipline: Do not force a trade in choppy or uncertain markets."
    pyramiding_plan = "N/A"
    scaling_plan = ("Stage 1: Await canonical TradePlan levels before defining exits. No exit orders are authorized here."
                    if trade_worthy else "Wait for clear trend alignment.")

    # NOTE: scaling_plan is populated with canonical trade_plan numbers in main.py
    # after the plan is built. Do NOT compute pivot/fib-based scaling here — that
    # would be an SSOT violation. Only set qualitative defaults here.

    if current_price and tech_indicators:
        pivots = tech_indicators.pivot_points
        fibs = tech_indicators.fibonacci

        if recommendation == Signal.BULLISH:
            psychological_guard = "NEVER average down into a losing trade. If price falls below support or hits your stop loss, cut the trade immediately. The market does not owe you a bounce."
            if trade_worthy:
                action_plan = "Enter Long (Market)"
                price_str = f"${current_price:.2f}" if current_price else "current price"
                pivot_str = f"${pivots.pivot:.2f}" if pivots.pivot else "N/A"
                action_plan_details = f"Strong bullish setup confirmed near {price_str}. Support is Pivot ({pivot_str}). If trend accelerates, target Fibonacci Extensions."
                pyramiding_plan = f"Aggressive Addition: Add 50% to position size IF price holds above R1 (${pivots.r1}) AND RSI stays < 70."
            else:
                action_plan = "Conditional Long Setup"
                s1_str = f"${pivots.s1:.2f}" if pivots.s1 else "N/A"
                r1_str = f"${pivots.r1:.2f}" if pivots.r1 else "N/A"
                fib_str = f"${fibs.ret_382:.2f}" if fibs.ret_382 else "N/A"
                # Fib 38.2% and S1 are often at different prices — present them as separate entries
                if fibs.ret_382 and pivots.s1 and abs(fibs.ret_382 - pivots.s1) / pivots.s1 > 0.005:
                    action_plan_details = (
                        f"Trigger A (momentum): close above R1 ({r1_str}) with confirmation. "
                        f"Trigger B (pullback to S1): buy bounce near {s1_str} with bullish candle. "
                        f"Trigger C (Fib pullback): buy near Fib 38.2% ({fib_str}) — note this is a separate level from S1."
                    )
                else:
                    action_plan_details = (
                        f"Trigger A (momentum): close above R1 ({r1_str}) for momentum entry. "
                        f"Trigger B (pullback): buy bounce near S1 ({s1_str}) / Fib 38.2% ({fib_str}) with bullish confirmation candle."
                    )
                scaling_plan = "Awaiting entry confirmation before finalizing exit stages."
                pyramiding_plan = "Do not pyramid until initial position is firmly in profit."
        elif recommendation == Signal.BEARISH:
            psychological_guard = "NEVER average up into a losing short. If price rallies past resistance, cover immediately. Infinite downside risk in shorts."
            if trade_worthy:
                action_plan = "Enter Short (Market)"
                price_str = f"${current_price:.2f}" if current_price else "current price"
                pivot_str = f"${pivots.pivot:.2f}" if pivots.pivot else "N/A"
                action_plan_details = f"Strong bearish setup confirmed near {price_str}. Resistance is Pivot ({pivot_str}). If decline accelerates, target Fibonacci Extensions."
                pyramiding_plan = f"Aggressive Addition: Add 50% to short position IF price holds below S1 (${pivots.s1}) AND RSI stays > 30."
            else:
                action_plan = "Conditional Short Setup"
                r1_str = f"${pivots.r1:.2f}" if pivots.r1 else "N/A"
                s1_str = f"${pivots.s1:.2f}" if pivots.s1 else "N/A"
                action_plan_details = (
                    f"Trigger: close below S1 ({s1_str}) for breakdown entry, OR short a rejection bounce near R1 ({r1_str}) "
                    f"with bearish confirmation candle."
                )
                scaling_plan = "Awaiting entry confirmation."
                pyramiding_plan = "Do not pyramid until initial position is firmly in profit."
        else:
            action_plan = "Two-Sided Conditional Plan"
            r1_str = f"${pivots.r1:.2f}" if pivots.r1 else "N/A"
            s1_str = f"${pivots.s1:.2f}" if pivots.s1 else "N/A"
            # Guard: only use pivot triggers when they straddle current price
            r1_valid = pivots.r1 and current_price and pivots.r1 > current_price
            s1_valid = pivots.s1 and current_price and pivots.s1 < current_price
            if r1_valid and s1_valid:
                action_plan_details = (
                    f"Long trigger: close above R1 ({r1_str}). Short trigger: close below S1 ({s1_str}). "
                    "Until then, keep size light and wait for structure confirmation."
                )
            else:
                pivot_str = f"${pivots.pivot:.2f}" if pivots.pivot else "N/A"
                action_plan_details = (
                    f"Price is near key pivot zone ({pivot_str}). Wait for a confirmed directional break "
                    "before committing to a side. Keep size minimal until structure confirms."
                )
            psychological_guard = "Patience is a position. Awaiting clear structural setup."
            pyramiding_plan = "N/A"
            scaling_plan = "N/A - Sideways Market"

    # Layman's Terms Executive Summary
    summary_parts = []
    
    # 1. State the trend and recommendation
    if recommendation == Signal.NEUTRAL:
        summary_parts.append("Directional edge is neutral right now. Use conditional triggers rather than forcing a discretionary entry.")
    elif recommendation == Signal.BULLISH and trade_worthy:
        summary_parts.append("High-probability BUY setup is active. Conditions support executing a long plan now with disciplined risk.")
    elif recommendation == Signal.BEARISH and trade_worthy:
        summary_parts.append("High-probability SELL setup is active. Conditions support executing a short plan now with disciplined risk.")
    else:
        if recommendation == Signal.BULLISH:
            summary_parts.append("Bias is bullish but execution is conditional. Enter only after trigger confirmation; avoid chasing mid-range price action.")
        else:
            summary_parts.append("Bias is bearish but execution is conditional. Enter only after breakdown/rejection confirmation; avoid premature shorts.")

    # 2. Add structural context
    trend_str = "an uptrend" if trend.direction == Signal.BULLISH else "a downtrend" if trend.direction == Signal.BEARISH else "sideways consolidation"
    summary_parts.append(f"The macro (long-term) picture is currently in {trend_str}.")
    
    if strength.signal == Signal.BULLISH and trend.direction == Signal.BEARISH:
        summary_parts.append("However, short-term momentum is fighting the overall trend, creating a dangerous 'falling knife' scenario.")
    elif strength.signal == Signal.BEARISH and trend.direction == Signal.BULLISH:
        summary_parts.append("Short-term momentum is currently cooling off, which may provide a dip-buying opportunity if support holds.")
        
    # 3. Add fundamental warning context
    if fundamentals and fundamentals.has_high_impact_events:
        summary_parts.append("WARNING: Extreme volatility is expected soon due to major upcoming economic news or earnings. Do not trade unless prepared for violent swings.")
        
    # 4. Action Summary
    if execution_state == "ready":
        summary_parts.append(
            f"Conclusion: Execute '{action_plan}' with {suggested_size_text}. Opportunity grade: {opportunity_grade}."
        )
    elif execution_state == "conditional":
        summary_parts.append(
            f"Conclusion: Conditional setup only. Use trigger-based entry and starter risk ({suggested_size_text}). Opportunity grade: {opportunity_grade}."
        )
    else:
        summary_parts.append("Conclusion: Stand aside until directional and trigger alignment improves.")

    executive_summary = " ".join(summary_parts)

    signal_conflict = _detect_signal_conflict(
        recommendation=recommendation,
        strength=strength,
        trend=trend,
        settings=settings,
        tech_indicators=tech_indicators
    )

    # Single decisive verdict: collapse score + conflict + breakout trap into ONE instruction.
    if not trade_worthy and not entry_blockers:
        entry_blockers.append('Setup remains conditional; required confirmation is missing')
    verdict_result = _domain_compute_verdict(
        entry_blockers=tuple(entry_blockers),
        recommendation=recommendation.value,
        trade_worthy=trade_worthy,
        score=score,
        conflict_type=signal_conflict.conflict_type if signal_conflict else "none",
        conflict_severity=signal_conflict.severity if signal_conflict else "none",
        conflict_guidance=signal_conflict.guidance if signal_conflict else "",
        breakout_trap=breakout_trap,
        breakout_reason=breakout_reason,
    )
    trade_verdict = TradeVerdict(
        verdict=verdict_result.verdict,
        headline=verdict_result.headline,
        detail=verdict_result.detail,
        color=verdict_result.color,
    )

    return TradeSignal(
        entry_blockers=entry_blockers,
        effective_conviction_threshold=effective_threshold,
        recommendation=recommendation,
        score=score,
        reasons=reasons,
        trade_worthy=trade_worthy,
        execution_state=execution_state,
        opportunity_grade=opportunity_grade,
        suggested_size_text=suggested_size_text,
        action_plan=action_plan,
        action_plan_details=action_plan_details,
        psychological_guard=psychological_guard,
        pyramiding_plan=pyramiding_plan,
        scaling_plan=scaling_plan,
        executive_summary=executive_summary,
        signal_conflict=signal_conflict,
        trade_verdict=trade_verdict
    )


def _detect_signal_conflict(
    recommendation: Signal,
    strength,
    trend: TrendAnalysis,
    settings,
    tech_indicators
) -> Optional[SignalConflict]:
    """Detect and explain contradictions between ADX momentum and directional signals. Delegates to domain layer."""
    adx = strength.adx if strength else 0.0

    trigger_up = None
    trigger_down = None
    if tech_indicators and tech_indicators.pivot_points:
        trigger_up = tech_indicators.pivot_points.r1
        trigger_down = tech_indicators.pivot_points.s1

    result = _domain_detect_conflict(
        adx=float(adx),
        recommendation=recommendation.value,
        trend_direction=trend.direction.value,
        strength_direction=strength.signal.value if strength else "neutral",
        trigger_up=trigger_up,
        trigger_down=trigger_down,
        rsi=(float(strength.rsi) if strength else None),
        price_change_percent=(float(strength.price_change_percent) if strength else None),
        vwap_dist_pct=(float(strength.vwap_dist_pct) if strength and strength.vwap_dist_pct is not None else None),
    )

    if result.conflict_type == "none":
        return SignalConflict(conflict_type="none", severity="none", headline="", guidance="")

    return SignalConflict(
        conflict_type=result.conflict_type,
        severity=result.severity,
        headline=result.headline,
        guidance=result.guidance,
        trigger_price_up=result.trigger_price_up,
        trigger_price_down=result.trigger_price_down,
    )


def finalize_trade_decision(signal: TradeSignal, plan: Optional[TradePlan]) -> TradeSignal:
    """Adapt the pure domain decision to the response models.

    Direction, readiness, blockers and plan actionability are decided in
    domain.signals.verdict; this function only maps that result onto TradeSignal.
    """
    decision = _domain_resolve_final_decision(
        signal.recommendation.value,
        signal.trade_worthy,
        signal.score,
        plan_present=plan is not None,
        plan_direction=plan.direction if plan else 'neutral',
        plan_entry_ready=plan.entry_ready if plan else False,
        plan_actionable=plan.is_actionable if plan else False,
        plan_errors=tuple(plan.validation_errors) if plan else (),
        verdict_available=signal.trade_verdict is not None,
        execution_state=signal.execution_state,
        existing_blockers=tuple(signal.entry_blockers),
        conflict_type=signal.signal_conflict.conflict_type if signal.signal_conflict else 'none',
        conflict_guidance=signal.signal_conflict.guidance if signal.signal_conflict else '',
    )
    signal.entry_blockers = list(decision.entry_blockers)
    signal.trade_worthy = decision.executable
    signal.trade_verdict = TradeVerdict(**vars(decision.verdict))
    if plan:
        plan.is_actionable = decision.plan_actionable
    if not signal.trade_worthy:
        signal.execution_state = 'conditional' if signal.recommendation != Signal.NEUTRAL else 'stand_aside'
        signal.suggested_size_text = '0.0x (no entry; await confirmation)'
    signal.action_plan = signal.trade_verdict.headline
    signal.action_plan_details = signal.trade_verdict.detail
    signal.executive_summary = f'{signal.action_plan}. {signal.action_plan_details}'
    signal.pyramiding_plan = 'Additions require a separately authorized campaign policy; no additions are authorized by this analysis.'
    signal.scaling_plan = 'No executable target ladder.'
    if plan and plan.direction != 'neutral':
        prefix = 'Confirmed plan' if plan.is_actionable else 'Reference only — no entry authorized'
        signal.action_plan_details += f' {prefix}: {plan.entry_basis}. {plan.stop_basis}'
        signal.scaling_plan = f'Canonical targets: TP1 ${plan.take_profit_1:.2f}; TP2 ${plan.take_profit_2:.2f}; TP3 ${plan.take_profit_3:.2f}. Exits depend on the separately authorized policy.'
    return signal


def build_decision_evidence(signal, trend, strength, mode, current_price, technical=None, expert=None,
                            session_vwap=None, volume_profile=None, relative_strength=None, volatility=None):
    frames = ANALYSIS_TIMEFRAMES[mode]
    bias = signal.recommendation.value
    readings = []

    def add(source, value, direction='neutral', detail=''):
        readings.append(DecisionReading(source=source, value=value, impact=evidence_impact(direction, bias), detail=detail))

    add(f"Primary trend ({frames['macro'][0]})", trend.direction.value.upper(), trend.direction.value)
    add(f"Execution momentum ({frames['execution'][0]})", strength.signal.value.upper(), strength.signal.value)
    add('ADX', f'{strength.adx:.1f}', detail='Trend strength only; ADX does not identify a buy or sell direction.')
    add('RSI', f'{strength.rsi:.1f}', detail='Momentum input; not a separate entry recommendation.')
    if volatility:
        add('ATR', f'{volatility.atr:.4f}', detail='Volatility in price units; used by the canonical plan, not a direction signal.')
    if session_vwap and session_vwap.vwap > 0:
        add('Session VWAP', f'${session_vwap.vwap:.2f} ({session_vwap.distance_pct:+.2f}%)',
            reference_direction(current_price, session_vwap.vwap),
            'One session reference; price location alone does not authorize an entry.')
    elif mode != 'long_term':
        add('Session VWAP', 'Unavailable', detail='Insufficient same-session data or usable volume; no directional conclusion is inferred.')
    if technical and technical.pivot_points:
        direction = reference_direction(current_price, technical.pivot_points.pivot)
        location = 'Above' if direction == 'bullish' else ('Below' if direction == 'bearish' else 'At')
        add('Pivot location', f'{location} reference pivot', direction, 'Reference pivot levels are consolidated under Technicals; not alternative trade targets.')
    if expert:
        direction = expert.get('or_broken', 'none')
        add('Opening range', f"{direction.upper()} · high ${expert.get('or_high', 0):.2f} / low ${expert.get('or_low', 0):.2f}",
            direction, 'First two completed 15-minute bars of the UTC day; a session observation, not a separate trade call.')
        add('Relative volume', f"{expert.get('rvol', 0):.2f}x", detail='Volume context, not proof of institutional activity or entry approval.')
    if relative_strength:
        direction = 'neutral' if relative_strength.is_outperforming is None else ('bullish' if relative_strength.is_outperforming else 'bearish')
        add('Relative strength', relative_strength.label, direction, relative_strength.description)
    if volume_profile:
        add('Volume profile', f'POC ${volume_profile.poc:.2f} · VAH ${volume_profile.vah:.2f} · VAL ${volume_profile.val:.2f}',
            detail='Historical volume distribution; not an independent mean-reversion instruction.')
    return readings
