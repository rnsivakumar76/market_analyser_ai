"""
Execution orchestrator (SRS V0.2 P4 — controlled adaptive trading).

Pipeline: latest analysis → advisory gates → ExecutionIntent →
risk gateway → (optional) practice-only OANDA order.

Hard rules:
- Champions only. Challenger/shadow outputs can NEVER reach this path.
- Orders are placed ONLY when ALL of: gateway approved, caller passed
  confirm=true, env AUTO_PRACTICE_ENABLED is truthy, and
  OANDA_ENVIRONMENT == "practice".
- Every decision (approved or rejected) is logged for audit.
"""

import json
import logging
import os
import threading
from datetime import datetime, timezone
from typing import Optional

from domain.trading.risk_gateway import (
    ExecutionIntent, AccountState, evaluate_intent, GATEWAY_MODEL_VERSION,
)
from domain.constants import EXEC_MAX_RISK_PCT_TRADE

logger = logging.getLogger(__name__)

MAX_DECISIONS_KEPT = 200
if os.environ.get('AWS_LAMBDA_FUNCTION_NAME'):
    _CACHE_DIR = '/tmp/market_analyser_cache'
else:
    _CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cache')
_FALLBACK_PATH = os.path.join(_CACHE_DIR, 'execution_decisions.json')
_lock = threading.Lock()


def auto_practice_enabled() -> bool:
    return os.environ.get('AUTO_PRACTICE_ENABLED', '').lower() in ('1', 'true', 'yes')


# ── Intent construction ──────────────────────────────────────────────────────

def _direction_from_signal(rec) -> Optional[str]:
    r = getattr(rec, 'value', rec)
    r = str(r).lower()
    if r == 'bullish':
        return 'long'
    if r == 'bearish':
        return 'short'
    return None


def build_intent(analysis, equity: float, risk_pct_cap: float = EXEC_MAX_RISK_PCT_TRADE,
                 snapshot: Optional[dict] = None, allocation: Optional[float] = None) -> tuple:
    """
    Build an ExecutionIntent from an InstrumentAnalysis-like object.
    Returns (intent, None) or (None, reason).
    """
    from domain.trading.practice import size_canonical_plan
    sig = getattr(analysis, 'trade_signal', None)
    plan = getattr(analysis, 'trade_plan', None)
    direction = _direction_from_signal(getattr(sig, 'recommendation', None))
    if not snapshot:
        return None, 'Verified broker snapshot is required; assumed balances cannot approve execution'
    if plan is None or not plan.is_actionable or plan.direction != direction:
        return None, 'A matching actionable canonical TradePlan is required'
    if getattr(sig, 'execution_state', '') != 'ready':
        return None, 'Signal is not ready for execution'
    verdict = getattr(sig, 'trade_verdict', None)
    if getattr(verdict, 'verdict', '') != ('TRADE_LONG' if direction == 'long' else 'TRADE_SHORT'):
        return None, 'The canonical trade verdict does not authorize this direction'

    # Per-unit risk distance; guard against degenerate levels
    # Use the stricter of configured risk and the gateway hard cap
    try:
        quote = snapshot['quotes']['asks' if direction == 'long' else 'bids'][0]['price']
        metadata = snapshot['metadata']
        sizing = size_canonical_plan(plan.entry, plan.stop_loss, plan.take_profit_1, direction,
                                     quote, snapshot['conversion'], equity, allocation or equity,
                                     risk_pct_cap, int(metadata['tradeUnitsPrecision']),
                                     float(metadata['minimumTradeSize']), float(metadata['maximumOrderUnits']))
        return ExecutionIntent(symbol=snapshot['instrument'], direction=direction,
                               entry_price=plan.entry, stop_loss=plan.stop_loss, take_profit=plan.take_profit_1,
                               units=sizing['units'], risk_amount=sizing['risk_amount'],
                               price_bound=sizing['price_bound'], strategy_version='champion',
                               source='signal', signal_score=sig.score), None
    except (KeyError, TypeError, ValueError) as exc:
        return None, str(exc)


# ── Advisory gates (before the risk gateway) ────────────────────────────────

def _advisory_gate_reasons(analysis) -> list:
    """Reasons this analysis must NOT produce an intent. Empty = pass."""
    reasons = []
    sig = getattr(analysis, 'trade_signal', None)
    sel = getattr(analysis, 'strategy_selection', None)
    prof = getattr(analysis, 'instrument_profile', None)
    regime = getattr(analysis, 'market_regime', None)

    if sig is not None and not getattr(sig, 'trade_worthy', False):
        reasons.append("Signal not trade-worthy")

    tq = getattr(sig, 'trade_quality', None) if sig else None
    if tq is not None:
        conf = getattr(tq, 'confidence', '')
        if str(conf).upper() in ('LOW', 'INSUFFICIENT'):
            reasons.append(f"Trade quality confidence too low ({conf})")

    if sel is not None:
        action = getattr(sel, 'action', '')
        if action == 'STAND_ASIDE':
            reasons.append("Strategy selection: STAND_ASIDE")
        elif action == 'CAUTION':
            reasons.append("Strategy selection: CAUTION (advisory)")

    if prof is not None and getattr(prof, 'drift_status', '') == 'DRIFT':
        reasons.append("Instrument drift: DRIFT")

    if regime is not None and getattr(regime, 'regime', '') == 'ABNORMAL':
        reasons.append("Market regime: ABNORMAL")

    return reasons


# ── Account state ────────────────────────────────────────────────────────────

def _account_state(equity_fallback: float = 10000.0) -> AccountState:
    """Live account state from OANDA practice; assumed fallback otherwise."""
    try:
        from . import oanda_executor
        summary = oanda_executor.get_account_summary()
        if summary:
            equity = float(summary.get('NAV') or summary.get('marginAvailable') or 0)
            trades = oanda_executor.get_open_positions()
            syms = tuple({t.get('instrument', '') for t in trades})
            return AccountState(
                equity=equity or equity_fallback,
                open_position_symbols=syms,
                state_source="live",
            )
    except Exception as e:
        logger.warning(f"Account state fetch failed, using assumed: {e}")
    return AccountState(equity=equity_fallback, state_source="assumed")


# ── Public API ───────────────────────────────────────────────────────────────

def evaluate_execution(analysis, equity_fallback: float = 10000.0, user_id: Optional[str] = None) -> dict:
    """
    Full dry-run evaluation: advisory gates → intent → risk gateway.
    NEVER places an order. Returns a decision dict for the API/audit log.
    """
    # Advisory CAUTION is logged but does not block; STAND_ASIDE/others block.
    from .practice_execution import evaluate
    return evaluate(analysis, user_id)


def execute_practice_order(analysis, confirm: bool = False,
                           equity_fallback: float = 10000.0, user_id: Optional[str] = None,
                           request_id: Optional[str] = None) -> dict:
    """
    Evaluate then — only if approved — place a PRACTICE order.

    Requires ALL of: confirm=true, AUTO_PRACTICE_ENABLED env, practice env.
    """
    from .practice_execution import execute
    return execute(analysis, user_id, confirm=confirm, request_id=request_id)


# ── Decision audit log ───────────────────────────────────────────────────────

def _fallback_load() -> list:
    try:
        if os.path.exists(_FALLBACK_PATH):
            with open(_FALLBACK_PATH, 'r') as f:
                return json.load(f)
    except Exception:
        pass
    return []


def _record_decision(decision: dict) -> None:
    from . import db as nexus_db
    symbol = decision.get('symbol', 'UNKNOWN')
    ts = decision.get('evaluated_at', datetime.now(timezone.utc).isoformat())
    if nexus_db.is_dynamo_enabled():
        try:
            nexus_db._get_table().put_item(Item=nexus_db._convert_value({
                'PK': f"EXECUTION#{symbol}",
                'SK': f"DECISION#{ts}",
                'entity_type': 'execution_decision',
                **{k: v for k, v in decision.items() if v is not None},
            }))
            return
        except Exception as e:
            logger.warning(f"Execution decision write (Dynamo) failed: {e}")
    with _lock:
        rows = _fallback_load()
        rows.append(decision)
        if len(rows) > MAX_DECISIONS_KEPT:
            del rows[:-MAX_DECISIONS_KEPT]
        try:
            os.makedirs(_CACHE_DIR, exist_ok=True)
            with open(_FALLBACK_PATH, 'w') as f:
                json.dump(rows, f, indent=1)
        except Exception as e:
            logger.warning(f"Execution decision fallback write failed: {e}")


def list_decisions(symbol: Optional[str] = None, limit: int = 20) -> list:
    """Recent execution decisions (audit view)."""
    if symbol:
        # DynamoDB path for a single symbol
        try:
            from . import db as nexus_db
            if nexus_db.is_dynamo_enabled():
                resp = nexus_db._get_table().query(
                    KeyConditionExpression='PK = :pk',
                    ExpressionAttributeValues={':pk': f"EXECUTION#{symbol.upper()}"},
                    ScanIndexForward=False, Limit=limit)
                return [nexus_db.dynamo_to_native({k: v for k, v in i.items() if k not in ('PK', 'SK')})
                        for i in resp.get('Items', [])]
        except Exception as e:
            logger.warning(f"Execution decisions query failed: {e}")
        rows = [r for r in _fallback_load() if r.get('symbol') == symbol.upper()]
        return rows[-limit:][::-1]
    return _fallback_load()[-limit:][::-1]
