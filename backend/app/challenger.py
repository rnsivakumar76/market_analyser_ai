"""
Champion–Challenger shadow evaluation (SRS V0.2 AI-FR-08/09).

Runs each active SHADOW challenger through the SAME signal generator on the
SAME inputs as the champion, records an agreement verdict, and persists it.
Challengers never produce orders, never touch risk limits — promotion to
champion is a manual owner action via set_status.
"""

import logging
from typing import Any, Optional

from domain.ai.challenger import evaluate_shadow, CHALLENGER_MODEL_VERSION

from . import challenger_store
from .models import ShadowEvaluation

logger = logging.getLogger(__name__)


def _challenger_settings(base_settings, overrides: dict):
    """Return a StrategySettings copy with challenger overrides applied."""
    if base_settings is None:
        return None
    clean = challenger_store._clean_overrides(overrides)
    if not clean:
        return base_settings
    try:
        return base_settings.model_copy(update=clean)
    except Exception:
        # Pydantic v1 fallback
        data = base_settings.dict() if hasattr(base_settings, 'dict') else dict(base_settings)
        data.update(clean)
        from .models import StrategySettings
        return StrategySettings(**data)


def run_shadow_evals(
    symbol: str,
    champion_signal: Any,
    signal_kwargs: dict,
    strategy_settings: Any = None,
) -> list:
    """
    Evaluate all active challengers against the champion signal.

    signal_kwargs must be the same kwargs dict passed to
    generate_trade_signal for the champion (minus 'settings').
    Returns a list of ShadowEvaluation models for the API response.
    Never raises — failures are logged and skipped.
    """
    try:
        challengers = challenger_store.active_challengers()
    except Exception as e:
        logger.warning(f"Challenger list failed: {e}")
        return []

    if not challengers:
        return []

    from .signal_generator import generate_trade_signal

    evals: list = []
    for ch in challengers:
        cid = ch['challenger_id']
        try:
            c_settings = _challenger_settings(strategy_settings, ch.get('overrides') or {})
            kwargs = dict(signal_kwargs)
            kwargs['settings'] = c_settings
            c_signal = generate_trade_signal(**kwargs)

            verdict = evaluate_shadow(
                champion_recommendation=champion_signal.recommendation.value
                    if hasattr(champion_signal.recommendation, 'value')
                    else str(champion_signal.recommendation),
                champion_trade_worthy=bool(getattr(champion_signal, 'trade_worthy', False)),
                champion_score=getattr(champion_signal, 'score', None),
                challenger_recommendation=c_signal.recommendation.value
                    if hasattr(c_signal.recommendation, 'value')
                    else str(c_signal.recommendation),
                challenger_trade_worthy=bool(getattr(c_signal, 'trade_worthy', False)),
                challenger_score=getattr(c_signal, 'score', None),
            )

            decision = {
                'agreement': verdict.agreement.value,
                'champion_recommendation': str(champion_signal.recommendation.value
                    if hasattr(champion_signal.recommendation, 'value')
                    else champion_signal.recommendation),
                'challenger_recommendation': verdict.challenger_recommendation,
                'champion_trade_worthy': bool(getattr(champion_signal, 'trade_worthy', False)),
                'challenger_trade_worthy': verdict.challenger_trade_worthy,
                'champion_score': getattr(champion_signal, 'score', None),
                'challenger_score': verdict.challenger_score,
                'notes': verdict.notes,
                'model_version': CHALLENGER_MODEL_VERSION,
            }

            if challenger_store.should_log_decision(cid, symbol, verdict.agreement.value):
                challenger_store.record_decision(cid, symbol, decision)

            evals.append(ShadowEvaluation(
                challenger_id=cid,
                challenger_name=ch.get('name', cid),
                agreement=verdict.agreement.value,
                challenger_recommendation=verdict.challenger_recommendation,
                challenger_trade_worthy=verdict.challenger_trade_worthy,
                challenger_score=verdict.challenger_score,
                notes=verdict.notes,
            ))
        except Exception as e:
            logger.warning(f"Shadow eval failed for {cid} on {symbol}: {e}")
            continue

    return evals
